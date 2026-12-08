# How to Build a Production-Ready RAG AI Agent in Python (Step-by-Step)

- Canale: Tech With Tim
- Video: https://www.youtube.com/watch?v=AUQJ9eeP-Ls
- Durata: 1:16:24
- Fonte: trascrizione automatica di YouTube (inglese), non corretta — contiene errori di riconoscimento (es. "ingest" = Inngest, "quadrant" = Qdrant, "rig/drag" = RAG, "unicorn" = uvicorn, "pedantic" = Pydantic, "UV ad" = uv add).

---

[0:00] In this video, I'll show you how to build an AI rig application in Python and how to get it ready to deploy to production.
[0:08] Now, I say that because I myself have made many AI projects on this channel, you've probably seen a few of them.
[0:14] And while those projects are super fun and cool and you can learn a lot, they're not ready to be deployed into the wild and used in a production environment.
[0:22] That's because they're missing observability, logging, retries, throttling rate, limiting all of the things that you need for a real production grade AI app.
[0:33] And in this video, I'm going to show you exactly how to get all of those things. And the good news is it's free. It's very easy to do.
[0:40] And I'm going to walk you through it step by step using something called ingest. Now I want to give you a quick demo of what the finished application will look like.
[0:48] Then we're going to dive in and we're going to start coding everything out. And to be clear, the stack that we're going to use in this video is going to be Python. That's where we're going to be writing all of our code.
[0:56] We're going to use Streamlit for the front end.
[0:58] We're going to use quadrant, which is a specific vector database which you can run locally, which I'm going to talk about when we get to that point.
[1:05] We're going to use ingest for all of the orchestration and observable. And then we're going to use things like LlamaIndex for ingesting PDFs.
[1:13] And we'll also use open AI for the AI components. I know that sounds like a lot, but don't worry, I will break it down and explain it step by step.
[1:20] Now let's have a quick look at a demo.
[1:22] Okay, so I'm on the computer and on the left hand side you can see a simple user interface that's built in Streamlit. Now what you can do here is essentially just chat with various PDFs.
[1:32] This represents a very simple drag application which is retrieval augmented generation. If you're not familiar with that. Essentially what it means is you can upload any file that you want.
[1:41] It will get vectorized, which means turned into a format that essentially can be really quickly searched and kind of pulled in by an LLM.
[1:49] And then we can ask a question so I can say something like, what does a road map engineer do?
[1:53] This is actually in one of the contracts that I uploaded here for my program dev launch, where we're hiring someone to help us build out roadmaps for students.
[2:01] And their position is road map engineer. Anyways, we'll wait a second here.
[2:05] It should actually generate the answer for us, and then it will give us that answer based on the document that was uploaded. So you can see it says a road map engineer is this.
[2:14] And then it tells us it pulled it from this source.
[2:16] Now in this case, four of them were the same sources because there's multiple information from the same source. And then the last one was this invoice four, which obviously didn't give us any relevant data.
[2:25] Okay. So that's kind of the application we're going to build.
[2:28] But what you may notice is on the right hand side of my screen I had this really interesting application open. Now this is what it just looks like. We're running the local development server.
[2:37] And essentially this gives us insights into everything that's happening in our application. So we can view our app. We can see that we have two ingest functions here.
[2:45] So we have one for ingesting a PDF. And then for querying the PDF we can look at them. We can actually manually invoke them directly from here if we want to test them out without a UI.
[2:55] And then we can view all of the runs of these different functions.
[2:58] This is the most useful part in my opinion, because for example, I was testing this earlier and I had a run that failed.
[3:05] Now, the way that I have this set up is that it's going to retry five times automatically. And you can see that every retry, it's telling us exactly how long it took to run.
[3:13] We can click into it. We can view the logs and see the error that occurred. I can copy it and kind of dive into that. And then I can actually rerun this particular step and test it again.
[3:23] Then we also have completed runs. So for example we can see that we had multiple steps in this run right here where we had to do
[3:30] an embed and search, come up with an answer, and we can see the results at every single step here. So we know exactly what's going on.
[3:38] And we can really have deep observability into our application, which is super important. Same thing with actually loading in a PDF.
[3:45] For example, you can see this whole thing took 3.4 seconds to load in chunk. It only took 74 milliseconds to actually embed.
[3:52] It took a little bit longer 1.9 seconds and then finalization 1.2 seconds where we returned the result. So that's a quick demo of the application.
[4:00] Don't worry, I'll make it all clear as we go through this tutorial. Now let's hop over to the code editor and start building this project.
[4:07] So before we dive into the code here, I want to explain to you the architecture of this project at a high level and the different components that we're going to use and why we're going to use those.
[4:16] Now, to do that, let's start by understanding what Rag is. Now Rag stands for retrieval augmented generation.
[4:23] Essentially all that means is that rather than relying on the base model or the base training from something like OpenAI
[4:29] or GPT four to generate a response for us, we're going to augment that by actually passing in additional data to the prompt.
[4:38] This data is typically going to be information from like a PDF document or from our own knowledge store, or something along those lines so that the LLM can reason based on data that's relevant to what we're asking.
[4:49] So in this case we're making a PDF Rag application. So that means we'll be able to upload any PDF that we want. And then we can ask questions about any of the information that's inside of those PDFs.
[5:00] What will happen is when we ask that question will search in the vector database for relevant information, will then take that relevant information, give it to our model by just actually putting it inside of the prompt.
[5:11] And then we'll tell the model, hey, reason based on this information and give us an answer. So for example, if we had some invoices or something and we ask, you know, how much did I pay? Tim.
[5:20] We would go and we would look through all of the invoices. We would take out the relevant information. We would pass it to the LLM, we would say, hey, let me use this information and answer the question.
[5:28] And then it would look at that and say, hey, you paid Tim $10 or whatever the amount is. Now, in order to do that. That involves having a vector database and some other components.
[5:38] Now, as I said, kind of the core of what I want to show you in this video is the fact that we can do this at a production level by using an orchestration tool called ingest.
[5:48] Now, this is very important because when we actually want to go to production, we need to be able to see what's happening. We need to have retries. We need to have throttling. We need to rate limiting.
[5:55] We just have observability and logging into what's going on with our AI app. Now, I'm thrilled to say that ingest has sponsored this video.
[6:03] Don't worry, they're completely open source. You do not need to pay for anything. You don't even need to make an account to be able to use this application. And that's exactly what we're going to do in this video.
[6:12] We're just going to use what's called their local dev server quickly going through it. You have all different kinds of ways that you can effectively run different steps.
[6:19] And this allows you to orchestrate, which just means kind of manage and organize all of the steps that are happening inside of your AI application.
[6:27] They have a Python SDK, which we're going to be using. They also have a TypeScript and JavaScript SDK, which is a little bit more popular.
[6:34] And you can see that this allows us to actually just have all of the orchestration immediately ready, so we can push this into production, see exactly what's happening, have it distributed across multiple servers.
[6:45] It's fault tolerant. We can see everything that's going on. And you'll see how much easier this actually makes development okay. That's ingest.
[6:52] That's the orchestration and the kind of, you know, production ready component. The next thing is we need a vector database.
[6:59] Now a vector database is just something that's going to store all of our data in a vector format.
[7:06] Now the way that this effectively works is we're going to convert textual data into this numeric vector. And we'll be able to search these vectors extremely fast for similarity.
[7:16] So what that means if I type something like color, right.
[7:19] Or, you know, whatever, some word that we would be able to turn that into a vector and then compare that vector similarity to all of the other vectors that we have in our database,
[7:28] which effectively just allows us to really quickly search through all of the documents that we're going to be uploading and find all of the relevant data so we can give it to the LLM
[7:36] I'm not going to go into this in a ton of depth, but a vector database is just a really fast database, specifically useful for use with LLMs that lets us search for similarity.
[7:46] That's typically what we're looking for in kind of documents or, you know, pieces of information, so we can pull it out and give it to our LLM.
[7:54] Now, in order to use the vector database, we're also going to use something called LlamaIndex.
[7:58] This is going to allow us to actually load in a PDF, and then to parse the PDF and essentially turn it into something that we can pass to quadrant, which is the local vector database that we'll be using.
[8:08] And then the last piece of the puzzle is we're going to be using open AI for our LLMs So using something like GPT we'll also use Streamlit for the front end.
[8:16] But we'll get to that later. Okay. So let's close all of that and let's go into PyCharm. And this is where I'm going to write all of the code. Now you can use any editor that you want.
[8:25] But I typically do recommend PyCharm because it is just the best for Python heavy projects. I also do have a long term partnership with PyCharm.
[8:33] So you guys can check it out. You can get a free trial, see if you like it of the Pro subscription by clicking the link down below.
[8:39] And you'll see through this video some of the features that it has that really does make it nice for these large projects. Okay, so first things first, I'm just going to go into full screen mode.
[8:47] So let's enter full screen. And I'm going to start setting up my dependencies for my Python project.
[8:52] Now what I'm going to do is I'm going to type you've init and then dot and I'm going to just do this inside of a folder that I've opened. So I've opened rag production app U-V.
[9:01] In the dot hit enter. It's going to initialize a new UV project for me. All right. Now we need a few dependencies here. So what we're going to do is type UV ad.
[9:10] And I'm going to start listing them out. Now first we need fast API. This is because we're going to write effectively an API that's going to be callable.
[9:17] To do this kind of PDF ingestion and the querying of the PDF. Essentially the drag application we're going to bring in ingest.
[9:24] Like I said this is what we're using for the orchestration. We're going to bring in llama dash index and then dash core.
[9:32] We're also going to bring in lama dash index dash. And this is going to be your readers dash file. This is going to allow us to read in a PDF.
[9:41] We're going to bring in Python dash dot env. This is going to allow us to load environment variables. We're going to bring in quadrant okay.
[9:50] So let's spell quadrant correctly dash client. This is going to allow us to connect to a quadrant vector database which again we can run locally.
[9:59] Then we're going to bring in unicorn. This is going to let us run the fast API server. We're going to bring in Streamlit. And we're going to bring in OpenAI. Okay.
[10:07] So these are all of the packages that we need. We're going to go ahead and hit on enter. And then it should install all of this for us okay. So that's going to take a second.
[10:15] Now that is done. Perfect. Now what I'm going to do from my application is I'm going to make a new file. And I'm going to call this dot env.
[10:24] Now this is where I'm going to put an environment variable for storing my OpenAI API key. That's because we're going to use OpenAI for this project. So let's just get it set up right now.
[10:33] So we're going to type open AI underscore API underscore key is equal to. And then I'm going to go back to my browser I'm going to go to platform.openai.com/api keys.
[10:44] This is where I can get an API key. In order to use this you will need to have a credit card on file with OpenAI.
[10:50] It should only cost you a few cents to do it with this project, but you also are welcome to use any other LLM that you want, assuming you know how to do that.
[10:57] And I have many videos on my channel that showcase. So I'm going to go make new secret key.
[11:02] I'm just going to call this Rag app and go create Secret Key. And then I'm going to copy this and obviously don't share it with anyone.
[11:09] I that's not a key that you want to leak. So I'm going to paste that inside of my dot env file. I'm now going to close that.
[11:17] And now we are kind of good to continue. So first things first I'm going to initialize my main.py file. Now inside of main.py.
[11:25] This is where I'm going to write the logic to create an API. Now what I'm going to do is use fast API to make a simple API essentially.
[11:33] And then I'm going to serve some of those API endpoints with ingest.
[11:36] The way that ingest works for our orchestration is that any endpoint that we want to essentially have more control over, have observability into.
[11:45] That's typically dealing with some AI component.
[11:48] So not something basic like, you know, adding an event to a database, but typically more for the AI operations that could take a long time or require the retries.
[11:55] We can wrap that endpoint in what's called a decorator. It's essentially just a line of Python code.
[12:01] And then ingest will automatically track everything that happens inside of that endpoint and give us kind of those logs that you saw earlier in the demo that I was showing.
[12:09] So right now, it's not going to make a ton of sense, because I need to set up a lot of stuff before we can see the benefit of it.
[12:15] But in the meantime, we're going to kind of write out or stub what the API might look like. Some of the functions that we're going to have inside of here.
[12:23] And then I'll show you how we connect this to ingest. So while we're building this application we can debug it a lot easier. Again, I know it's going to be a little bit confusing when we start.
[12:31] It just requires a little bit of code before it can start to become useful. So bear with me here. So we're going to start writing our imports here.
[12:39] We're going to import the logging module. We're going to say from fast API import fast API like that.
[12:46] We're then going to say imports.
[12:48] And this is going to be ingest. We're then going to import ingest. Don't fast underscore API.
[12:56] That's because it directly kind of connects with fast API.
[13:00] We're going to say from dot env import load env and that is almost everything that we need.
[13:08] We're also going to import Uuid. And this is to create a unique ID we're going to import OS.
[13:14] We're going to import date time.
[13:17] And we're going to say from ingest docs experimental all imports AI okay.
[13:25] And we need to spell experimental correct. And we need to spell experimental correctly. So let's do that. And let's just put all the imports together.
[13:33] So they're a little bit more organized okay. Now we're going to call the local env function. What this is going to do is load the environment variables inside of this dot env file.
[13:43] Now we're also going to start creating some of our clients. So we're going to say app is equal to fast API.
[13:48] And above that we're going to say the ingest underscore client is equal to the ingest dot ingest like that.
[13:57] Now inside of here we're going to give this an app ID I'm going to explain all of this in a second. So bear with me. We're going to call this our Rag application.
[14:05] We're going to say logging is equal to and this is going to be logging dot get and this is going to be logger.
[14:12] And for the logger we're going to get the unicorn logger because we're going to run this with unicorn. We're going to say is production is equal to false.
[14:21] This is really important when we're doing this in development mode. We need to make sure we disable the production.
[14:27] Because in production this is going to require us to have a little bit more security essentially to call these ingest functions, which I'll explain later.
[14:35] We're going to have serializer is equal to ingest.py Dentek serializer.
[14:42] And that is because Inngest supports pedantic typing. And we're going to use some of those type hints and typing system here in this video. If you don't know what that is.
[14:49] Essentially, this is a really good typing system in Python that allows us to essentially define the types of different variables in this dynamically typed programing language.
[14:58] Okay, now what we're going to do is down here we're going to serve the ingest endpoint.
[15:04] So we're going to say ingest dot fast underscore API. And then this is going to be dot serve. And then what we're going to do is we're going to serve app.
[15:13] And we're going to serve the ingest underscore oops. If we can type this correctly client. And then we're going to put a list.
[15:20] And this list is going to include the functions from ingest that we want to serve.
[15:24] So like I was saying really what we're doing right now is we're just setting up kind of like a normal API using fast API.
[15:30] We could go here and we could say something like, you know, app dot get and we could just define the endpoint here. You know, get notes or something and just write like a normal standard fast API endpoint.
[15:40] We could run the application with unicorn like we normally would if you've ever used fast API before. If not, don't worry about it and it would just work. That's fine.
[15:49] However, when we have kind of AI heavy logic, we want that orchestration on top of it that I was showing you.
[15:56] So if that's the case, then what we're going to do is we're going to create something called an ingest function.
[16:01] Now, when we make an ingest function because we have this line right here, ingest will automatically kind of serve that function for us.
[16:10] And it will connect to the ingest development server, which I'm going to run for us in a minute and show you what that means.
[16:16] Effectively, what will happen is we'll have this server that now is sitting between our API and our client. So let's say we have some front end, right?
[16:24] So we'll want to use the application.
[16:25] What they'll do is they'll say okay I want to upload into PDF rather than directly sending a request to our API.
[16:33] Here, they're going to send a request to the ingest server.
[16:36] The ingest server is going to take that request, and it's going to forward it in the correct format to our API. It's then going to call the ingest function that we're going to write in just one second.
[16:46] And it's going to go through that process of logging it, making sure that it's retrying. If possible, tracing all of the errors and giving us all of those benefits.
[16:54] So let's look at a quick example of how we set up one of those functions.
[16:58] So we're going to say at and then this is going to be ingest underscore client dot create underscore function okay.
[17:07] Now when we make the function what we're going to do is we're going to say the function id is equal to. And then we just give this some human readable name.
[17:15] In this case I'm going to say rag and then ingest okay PDF like that.
[17:22] Now on the next line we're going to specify the trigger.
[17:26] Now the way that a function is triggered or called is by some event being issued to the ingest server.
[17:34] Now that event can be triggered from a client. So something like a front end. Or it could be triggered from another function. So like one of our functions could call another function.
[17:42] And we could have kind of this large chain of events that are occurring. So we have an event an event typically triggers one or more functions to run.
[17:50] And there's all kinds of advanced stuff that you can do with events and kind of with this flow that I'm going to show you. So we're going to say ingest dot trigger event like that.
[18:00] For the event, we need to give this a name that we could call from code. So we're going to say rank slash ingest underscore PDF.
[18:08] And what I've just said is okay whatever this event is sent or kind of yeah is triggered if that essentially we're going to run this ingest function.
[18:18] Okay.
[18:18] Now if that's all that we need for right now inside of this decorator, which is what this thing is called beneath here we need to define the function. It's going to be async.
[18:27] So we're going to say async define drag underscore ingest. And then this is going to be PDF. And then inside of here we're going to take in some context.
[18:35] Now the type of the context is going to be ingest dot context. And what we're going to return for right now is nothing. But we will set the type later.
[18:44] And sorry this needs to be ingest with two x okay.
[18:48] So now that we've done this we've created this function that's going to be effectively controlled by ingest and the development server which again I'm going to run in one second when someone triggers this event this function will run.
[18:59] We'll get the context of the event which can be like parameters or data or values that we want to pass here.
[19:05] And then we can start doing whatever it is that we want to do using some of kind of the flow control inside of interest.
[19:12] So if I want to just make a really simple example, I can literally just do something like return Hello World, right?
[19:19] I can just return pretty much anything that I want so long as it would be valid kind of Json or Python object that is, what do you call it? Serializable.
[19:27] So I made this function now and when you call it, it just returns hello world.
[19:31] But because it's an ingest function, we get the benefit of having the observability, which I'm going to show you now. Okay. So I promise it's going to all start making sense in just one second.
[19:41] What we're going to do to start is we're going to run our Python API. So to do that we're going to type you've run it, you've a corn.
[19:50] And then this is going to be Main Colon app. Now the reason why I'm doing that is because the name of our file is Main.py.
[19:57] And because the name of our fast API application is app. Okay. So I'm going to do that. I'm going to go ahead and press on run.
[20:04] And it says it got an unexpected ID keyword here of logging okay. So this should not say logging. It should say logger for the ingest client.
[20:13] So let's just quickly fix that and rerun. And hopefully we should be good to go. And there you go. We can see that our API is now running okay.
[20:20] So the API is running which means this function is technically available to be called.
[20:25] However as I mentioned, what's going to happen is we're going to have something called the ingest server, which is going to essentially control the invocation of this ingest function.
[20:34] So in order to have that server running well we need to run it. So what I'm going to do is run a command on my computer. You'll be able to run this as well.
[20:42] That will run this local development server. And this is a huge advantage where this is open source. You can run it locally on your own computer. Of course you can use their managed solution as well.
[20:50] And if you go into production you're going to have to deploy some instance of the server. But in this case locally it's very easy.
[20:56] So what we're going to do is make sure that we have Node.js installed on our computer, and we're going to type Npx and then ingest dash client at latest.
[21:07] And then we're going to type dev dash u. And we're going to put essentially a link to our API.
[21:13] So if we go here we can see that our API is running on port 8000. So what we're going to do is we're going to write that we're going to go http colon slash slash.
[21:22] And then we're going to go 127.0.0.1 which is effectively localhost.
[21:27] And then this is going to be port 8000 slash API slash ingest.
[21:33] And then we're going to go dash dash no dash discovery okay. Now what this is doing is it's going to run this development server for us.
[21:42] And it's going to tell the development server, hey, I want to connect to an application running on port 8000. And then I put slash API slash ingest which is essentially this okay.
[21:53] So ingest will serve an endpoint at slash API slash ingest. And that endpoint will kind of control the ingest functions.
[22:00] So I'm going to go ahead and run that. And as soon as I do it's going to just install that for me. and of course I spelt it incorrectly. It should not be ingest client.
[22:07] It should be ingest CLI. I don't know why I put client there. Let's fix the command and ingest dash client.
[22:14] Excuse my dictation tool there I right sorry not client dash cli. I keep saying client. Let's just look at again. So I want to make sure you guys know exactly what the command is.
[22:22] Nnpc's ingest cli at latest dev dash you. Nothing else changes other than the fact this is the CLI tool.
[22:30] And you can see that it's now running this. And it tells us that this is running on port 8288.
[22:37] So what we're going to do is we're going to open up our browser here and we're going to go to localhost port. And then we can copy this 8288.
[22:46] When we do that you should see something that looks like this being served on your computer. This is the user interface for the ingest development server.
[22:54] And what we're able to do now is if we go to apps, we should be able to sync with this. However, it's telling us there's some error here. This is not synced properly.
[23:02] So let's make sure that our API is running okay.
[23:05] We can see the we're getting a internal server error because we didn't actually put this function that we need to serve inside of this functions list.
[23:13] So excuse me let's fix that. We're going to go right. Ingest PDF. We're just going to put that inside of here and then save.
[23:19] And then what we can do is just shut this down and restart our API okay. So now we're actually serving this function. And now if we go back here let's refresh this.
[23:29] And you can see let's close this. We can delete this application that we have this Rag app that's showing up as connected okay. Under our apps.
[23:37] And it has one function called Rag ingest PDF. We can view the function. So if we go here we can take a look at it I can open it up.
[23:44] And if I want to I can invoke the function just by essentially calling it right or passing this kind of event trigger from invoke.
[23:52] I can pass any data that I want. In this case, we can just leave it empty, and then I can press the invoke function. When I do that, we see that a run now appears under runs.
[24:01] And if I click on this we can see exactly what happened. So it says it took, you know, 35 milliseconds with a two millisecond delay. And if we look at this we can see this was the input right.
[24:10] So this is the ID. This is the name of the function. This is the data. So this is the function ID. You know all of this kind of stuff. This is the timestamp.
[24:17] And if we look at the output we can see that we got hello. And then colon world okay. And then we can rerun this again if we want. Now we have another run that we can look at.
[24:25] We can see all of the information related to it.
[24:27] And this is extremely useful not just for debugging the application but for if we actually put this into production. And then if we go to events here, you can see that this event occurred right.
[24:37] Ingest function finished. And then we also had these functions that were triggered when we invoked a particular function. Okay. All right.
[24:44] So that is kind of a quick example of essentially how we connect ingest. And now we just leave this development server running.
[24:51] So I'm just going to keep running the whole time. And we can keep kind of turning on and off our API as we make changes to it.
[24:58] So what we're going to need to do now we have this function. We kind of made the connection we need to start actually implementing the Rag features.
[25:06] All right. So let's move on to our vector database. Now as I said we're going to be using quadrant for this database.
[25:12] And we need to write essentially kind of like a database client that's going to allow us to create the database, load data, search data, etc..
[25:21] So in order to do that what we need to do is we need to run quadrant locally on our own computer. Now in order for this step to work, you will need Docker installed on your machine.
[25:30] I would highly recommend just downloading Docker Desktop. Okay, now what we're going to do is we're just going to make a new folder inside of our application here.
[25:38] And we're going to call this quadrant underscore storage okay.
[25:42] And this is going to be the volume effectively where we store the vector database that we're going to use in our application. Now what I'm going to do is copy in a command.
[25:51] And you can pause the video and you can type it out if you want. That's going to allow us to essentially run quadrant locally on our own computer.
[26:00] Now what I'm doing is I'm saying docker run D for Damon, the name of the container is going to be quadrant.
[26:07] You can name this anything that you want. So if we want to go back we can name it you know quadrant. Let's go here rag DB or something.
[26:15] Doesn't matter. We're going to say the port that we're running on is 6333. This is the standard port. And then for the volume that we want to attach here we're going to print the working directory.
[26:25] This is going to work only if you are on windows.
[26:28] If you're on Mac or Linux you're going to have to change this command slightly, which I'll talk about in a second. I'm going to go slash quadrant storage.
[26:34] This is the what do you call it folder that we're currently inside of. So that's why I'm doing that. And then slash quadrant slash storage.
[26:42] And then I'm saying quadrant quadrant, which is the what do you call it. Image that I want to run at this container from. Okay. I know it's a little bit confusing.
[26:50] The reason why I have to do this print working directory thing here with the dollar sign is because for some reason, in PowerShell, this messes up a little bit. It doesn't work locally for you.
[26:59] You should be able to just replace this with a dot slash which references the local directory.
[27:04] Worst case, you can put the full path to where you want to have this storage, and it doesn't need to be in the same directory as the application, so it's completely up to you.
[27:12] If you're on windows again go with this okay.
[27:15] So dollar sign and then and sorry I think this needs to be inside. Parentheses not braces. If you're on Mac or Linux go with dot slash.
[27:24] And then again make sure you have this quadrant storage created in this directory that you're referencing. Okay. So we're going to go ahead and run this.
[27:33] You shouldn't really see any output. You should just get some random string that kind of looks like a hash here. And then it should just be done. Now in the background.
[27:40] If you open up Docker Desktop, you should see that there is now a new container that is running. So let's wait for this to load for a second. Okay.
[27:48] And you can see I just loaded we have quadrant rack DB. It's running. We have the container ID we have the image. We have the ports. And we can control that from here okay.
[27:57] And I'm just going to shut down this other container that I don't know why that's running because I don't need this active. So let's just delete that okay.
[28:05] Anyways there we go. Now we have quadrant running and we're able to connect to it from our, code.
[28:12] So what we're going to do is we're going to make a new file here. And we're just going to call this vector underscore db dot pi.
[28:20] Okay. We can add that to get. That's fine.
[28:22] And inside of here we're going to write the code that will allow us to connect to our quadrant database and to search something in the database.
[28:29] So what we're going to do is we're going to say from quadrant okay. If we can spell this correctly underscore client we're going to import the quadrant client.
[28:39] We're then going to say from the quadrant client dot models we're going to import the vector params, the distance and the point structure okay.
[28:53] And we're going to make a class.
[28:54] Now for the class we're going to call this just quadrant storage. We're going to do in initializations.
[29:02] We're going to say define init. We're going to take in self. We're going to take in some URL.
[29:07] And by default the URL is going to be http colon slash slash localhost colon 6333.
[29:14] Then we're going to take in a collection. So for the collection I'm going to call this documents. This is going to be the collection where we're storing the information essentially.
[29:23] And we're going to take in the dimensions or dim.
[29:26] And this is going to be equal to 3072 okay. Now there's a lot of stuff to explain when it comes to vector databases.
[29:34] Essentially with this quadrant database that we're using, it's very high performance and we can run it locally.
[29:39] However realistically in production you would actually deploy this database out and then you would probably end up changing this URL.
[29:46] So you're connecting to the deployed instance or you're using quadrants kind of managed service. Right.
[29:51] I don't really know exactly how that works, but they obviously have their own, you know, thing that they'll try to sell you. So here we can go self dot client is equal to.
[30:01] And then we're going to bring in the quadrant client. We're going to pass the URL equal to URL. And we're going to say the timeout is equal to 30s.
[30:08] So if we don't connect in 30s and we essentially crash this program, we're going to say self dot collection is equal to collection. So we store that as a variable.
[30:16] And then what we're going to do is we're going to create a new collection in our vector database inside of this quadrant storage folder.
[30:25] You can see now we have this collections folder, right. We have these aliases, a few other pieces of data. So what we're going to do is say, all right, do we already have a collection called docs.
[30:33] If we don't create one or sorry. Yeah. If we don't create one, if we do then we don't need to create one. So we're going to say if not it's going to be self dot client dot.
[30:42] And this is going to be collection underscore exists. And you could see the autocomplete coming here from PyCharm. We're going to put in the name self dot collection.
[30:51] Then what we're going to do is say self dot client dot create collection.
[30:57] And for the collection we're going to say the collection name is equal to self dot collection. And we're going to say the vector.
[31:04] And this is going to be underscore config is equal to the vector params. The size of our vector is going to be the dimensions.
[31:12] And we're going to say the distance is equal to distance dot cosine.
[31:15] This is the algorithm or formula or whatever you want to call it, for calculating the distance between different points in our vector database.
[31:21] Again, without getting into any advanced linear algebra here, which is kind of the foundation of how vector databases work, what we're going to have is a certain number of dimensions.
[31:30] This is effectively kind of the number of values that we have inside of our vector. And we're going to kind of turn these text documents into vectors.
[31:40] We're then going to compare these vectors against each other using this distance formula. And vectors that are closer to each other in this vector space have kind of similarity.
[31:50] At least that's what we're hoping for.
[31:52] So we'll be able to really quickly find those factors that are close to us, pull them out of the database, get their original text data, and pass that to our LLN.
[32:01] So that's what we're setting up here. With this initialization. Now we're going to make a function here called Upsert. This just means essentially insert and update.
[32:08] And we're going to say self IDs vectors and payloads. And what we're going to do is say points is equal.
[32:17] And then we're going to have a new, what do you call it. List comprehension here. And we're going to say this is point struct.
[32:24] And then this is going to be id equals IDs. Eye vector equals vector.
[32:31] And then eye or vectors eye. Sorry. And then we're going to have payload is equal to payloads.
[32:39] Eye for I in range. And then this is going to be the Len of IDs.
[32:46] Now what this is going to do is it's going to get all of the associated IDs vectors and the payloads from these three lists effectively and create a point structure, which is what we need to create in order to insert this into our vector database.
[33:00] And then we're going to insert it sort of say self dot client dot upsert okay.
[33:07] We're going to upsert the what is it self collection. So let's type this correctly self dot collection.
[33:15] And then we're going to say points is equal to points okay.
[33:19] So the idea here is that we're going to pass a series of IDs which is a list a bunch of vectors, which is kind of the vectorized version that's going to be in a dimension of 3072.
[33:29] And then payloads and payloads is going to be real data, data that's actually human readable. They kind of represents the information that we've vectorized.
[33:37] We're going to convert all those three things into this point structure, which is just what's required for it quadrant.
[33:42] And the way that we're doing this, and we're going to insert that into the vector database okay. So that allows us to now add vectors effectively.
[33:52] And the more important thing is searching for vectors. So we're going to say define search. We're going to say self.
[33:57] We're going to say query underscore vector like that. And we're going to say top k. This is going to be an int.
[34:05] And by default it will be equal to five.
[34:08] Then we're going to say results is equal to self dot client dot search.
[34:14] And we're going to search the collection underscore name equal to self dot collection. We're going to say the query vector is the query vector.
[34:24] We're going to say width payload is true. And we're going to say the limit is equal to top underscore k.
[34:31] Now top k just means that we're looking for this many results from the vector database. So we're going to look for five results. In this case we could look for two.
[34:40] We could look for ten. We could look for 20. Obviously the more you look for the longer this could potentially take. But it's still very very fast. Okay.
[34:47] Then we're going to say context is equal to an empty list and sources is equal to an empty list. So the reason we have these variables is because I need to get all of the context or information.
[34:56] I want to store that in one list.
[34:58] And then I want to get all of the sources to the documents essentially that we pulled this information from.
[35:03] So I'm going to say for in results I'm going to say payload is equal to get attribute or get adder.
[35:11] This is going to be our payload or none. And then or we're going to have this empty dictionary.
[35:19] We're going to say text is equal to payload dot. Get and we're going to get text or we're going to get an empty string.
[35:26] And we're going to say source is equal to payload dot. Get.
[35:31] And we're going to say source or an empty string okay. Now what we're going to do here is we're going to say if text okay.
[35:39] So if there is text we're going to say context dot append text. And sources dot append source.
[35:46] And actually this just reminds me I'm going to just convert the sources into a set because I don't want to keep adding the same source over and over again. So we're going to say context is dot add.
[35:55] And then rather than append we're going to say dot add source.
[35:58] And then what we're going to do down here is we're going to return and we're going to say contexts, and we're going to return the context.
[36:06] And then the sources. We're going to convert to a list and we're going to return the sources. So what this is going to do is it's going to search our vector database.
[36:13] It's going to get the relevant results based on this query vector, which again we'll look at in a little bit. And then we're going to pull out all of the sources and the context.
[36:21] And return that okay. So that's that for the vector database.
[36:27] Now one thing to note, the way that I've done this is that we are going to lose which context is associate with associated story with which source. So if we wanted to we could change it back.
[36:36] And then we would have kind of the related data based on the indices. In this case, I think it's fine just to have it as a set. So that's our vector database.
[36:43] The next thing that we need to do is have a way to essentially read in a PDF. So I'm going to make a new file.
[36:49] And this new file is going to be called data_loader.py.
[36:54] Now this is where I'm going to use my index to load in PDF documents and to embed them.
[37:00] Because what we just did is we made the vector database, which will allow us to upload essentially vectors and search for vectors. But the thing is I still need to create the vectors.
[37:10] So let's do that now. So I'm going to say from OpenAI import OpenAI I'm going to say from Lama index dot readers okay.
[37:21] Dot file import the PDF.
[37:24] And then reader I'm going to say from Lama index score dot node parser okay.
[37:31] Import the sentence splitter. And then I'm going to say from dot env import low dot env.
[37:40] Now I'm going to call the local env function again in here. And I'm going to initialize an OpenAI client. So I'm going to say client is equal to OpenAI.
[37:48] Now because we've defined this variable OpenAI API key inside of this file.
[37:54] We don't need to actually pass anything else to what is it here, this client, it will just automatically find and look for that variable. And because it exists, it will essentially allow us to use OpenAI.
[38:04] Now let me briefly discuss what we're about to do here. So we're going to effectively load in a PDF. Now when we load in a PDF that could be very large.
[38:12] It might be, you know, a thousand pages long. We can't just embed the entire PDF.
[38:17] And by a way, embed means just effectively convert it to a vector so we can store it in the database instead.
[38:22] What we need to do is chunk it, chunk it means we need to break it down into smaller pieces and then embed those smaller pieces.
[38:30] And the size of the pieces is relevant here. We don't want anything that's too big, but we don't want anything that's too small.
[38:35] So we still have a lot of really relevant data, but we don't have, you know, massive amounts of data or really tiny pieces of data that are going to be hard to search for.
[38:44] So what I'm doing here is I'm going to use Lama index to read in our PDF, and then to split all of the sentences in that PDF into chunks.
[38:53] We're then going to take those chunks, we're going to embed them. And then we're going to store that in the vector database. So what we're going to say is our embed underscore model is equal to the text embedding.
[39:03] And not this one. It's going to be dash three dash lunch. There's all kinds of models that can embed text for you. In this case we're using OpenAI.
[39:11] Is this a pretty popular one. And we're going to say the embed underscore dimension is equal to 3072.
[39:17] And we need to make sure that matches what we have inside of our vector database, which is 3072 okay.
[39:24] This is effectively how large the vector is for the text that we're embedding. Then we're going to say our splitter is equal to the sentence splitter.
[39:32] We're going to have a chunk size. I'm going to say chunk size is 1000. And the chunk overlap. And the chunk overlap is how much of the end of one chunk is included in the beginning of another chunk.
[39:43] The reason why you would have an overlap is because if you have a sentence like hello world, my name is Tim. Let's say we want to split this right into two chunks.
[39:52] Well, we might have one chunk that is Hello World might have one where his name is Tim.
[39:56] Now, what we would do if we had an overlap of, let's say, one or something, and one representative word is in the first chunk we would have. Hello my.
[40:03] And then in the second one we would have my name is Tim, where we would kind of duplicate the word at the end in the beginning of this chunk.
[40:10] So we don't potentially lose a lot of relevant context. So in my case I'm going to go with a chunk overlap of 200. This represents characters by the way, not words.
[40:19] So that we're able to kind of split it properly okay. Now anyways.
[40:23] So hopefully that makes sense in terms of how that's going to split, but it's just going to do essentially sentence splitting for us. And create all these chunks.
[40:30] We're then going to say define load and underscore chunk underscore PDF. We're just going to take in a path to the PDF which will be of type string.
[40:40] Now we're going to say our documents are equal to the PDF reader dot load data. And we're going to say the file is equal to the path.
[40:49] This is just going to look for the PDF and it's going to load it. We're then going to say text is equal to and we're just going to pull out the text.
[40:56] We're not looking at images or anything.
[40:58] And we're going to say dot text for D which stands for what is it kind of data or document for D in docs.
[41:06] If get at our D text. None.
[41:12] So what this is going to essentially say is okay, we're going to get all of the text content for every single document inside our documents. All right.
[41:20] If this document, has some text attribute, because you might have a PDF that only has images, for example, not text, we're then going to say chunks is equal to this.
[41:30] We're going to say for t in text. And we're going to say chunks dot extend.
[41:37] And then we're going to say splitter okay dot split text. And we're going to split this with T.
[41:43] And then we're going to return our chunks okay. So this is the chunking process. Again I don't want to break it down too much further than that.
[41:52] Effectively we're taking the PDF turning it into smaller pieces of textual data. And then we're going to embed each of those pieces of data. So the next function we're going to have is embed underscore text.
[42:02] This is going to take in our text which is going to be a list of type string.
[42:08] This is then going to return I'll just type it manually here a list of list of type float which is effectively what our vectors are going to look like.
[42:16] We're going to say response is equal to clients. Dot embeddings dot create. We're going to pass the model which is the embed model.
[42:24] And we're going to say the inputs is equal to text.
[42:28] We're then going to return item dot embedding for item in response dot data okay.
[42:38] So what this is going to do is it's going to send a request to OpenAI.
[42:40] It's going to pass all of the text, which is all of the text that we've kind of chunked here already.
[42:45] It's going to embed them, which means convert it into a vector, which we can store in the vector database. We're then going to go through the result here. So response dot data.
[42:52] And we're just going to pull out the embedding itself. We don't care about any of the other metadata that's going to be included. So that's our data loader. That's our vector database.
[43:00] And now we're going to move over to Main.py okay. Now I want to be able to test the ingestion of a PDF first.
[43:07] So I'm going to write this function by using some of the functions that we just wrote here. And then we'll kind of continue in. There's a bit more advanced stuff that we want to get into.
[43:17] All right so let's start by importing some of the stuff that we just wrote.
[43:20] So we're going to say from data loader import the load in chunk PDF and import the embed text.
[43:28] We're then going to say from the vector underscore database import okay the quadrant storage like that a quickly I'm also just going to make a new file here.
[43:40] I forgot to do this where I'm going to create some custom Python types. So I'm going to call this custom types.py. The reason for this is that I want to have these types of that.
[43:49] I can make my application a little bit more readable, and I can import and use pedantic which is supported in ingest. So I'm going to say import pedantic.
[43:59] And I'm just going to write some really simple Python classes that represent some types that I'm going to use in my app.
[44:04] So I'm going to say class and I'm going to say rag, chunk and C. And this is going to be pedantic, dot based model.
[44:14] And then what I'm going to do is say chunks. And this is going to be a list of type string. And I'm going to say the source ID string is equal to none.
[44:23] Now what this type is going to represent is essentially the result.
[44:26] After we chunk and get the source for a particular PDF document, I'm then going to say class, and this is going to be Rag.
[44:35] If we can spell this correctly Upsert result. This is going to be the result after we upsert a document.
[44:41] So we're going to say pedantic pick dot based model, and then we're just going to say ingested.
[44:48] And this is going to be an int just representing how many. What is it. Things that we ingested. We're then going to say class.
[44:55] And this is going to be rag search results. So you can guess what this one is. When we're searching for some text that's what we're going to have here.
[45:03] We're going to have pedantic dot based model. And then we're going to have the context which is going to be a list of type string.
[45:11] And we're going to have the source is, which is going to be. If we type this correctly a list of type string, then we're going to have one more.
[45:21] This is going to be class rag query result. So this is different than the search result.
[45:28] This is the query that the user is actually sending. What is it to the endpoint. So we're going to say pedantic dot based model.
[45:35] We're going to say the answer is of type string. We're going to say the sources is list of string.
[45:42] And we're going to say the number of contacts is an int okay. So I think that's all we need for our custom types.
[45:51] Let's go back to main. Let's now import these custom types. And then we can use them in this first function. We'll test it and then we'll move on to the next one.
[45:59] So we're going to say actually from custom types imports. And then we need to import all of these. So what did we have. We had the right query result.
[46:07] We had the search result. We had the upsert result. And we have the rank chunk and source okay. So now let's go into this function that we wrote.
[46:16] And let's start setting it up to actually utilize ingest properly and to kind of perform the steps that we need.
[46:22] So first things first, what I'm going to do is kind of explain to you a little bit about how this works when we actually run and ingest function.
[46:30] So as you saw, we kind of have a diagram that looks like this, right. We have ingest, which is kind of the execution engine or the local server.
[46:37] We send a request to there that then sends a request to our API endpoint. The API endpoint then goes to our ingest function.
[46:44] And then inside of the function we can have these things called steps.
[46:48] Now each step is kind of an individual operation that we're going to track that we could retry if needed, and that we're going to kind of observe, right, and get all of the logging and the information for.
[46:59] So if I just go quickly over to overview here, you can see right, that there's kind of three main things in ingest.
[47:03] We have the triggers which we've already kind of talked about where it's essentially events that can trigger something to run. Right. It could be a webhook, could be a cron schedule.
[47:11] It could be a manual trigger. Like in our case we have flow control, which we're not really getting into right now. But we will talk about the concurrency, the throttling and all of that later on.
[47:20] And then we have steps.
[47:21] And steps are kind of how we convert a function into a workflow with multiple retrievable checkpoints.
[47:29] So if you look at an example right here we have this step right. We're saying okay we're going to run step one which is getting data. We're going to wait for that step to finish.
[47:36] And then we're going to save the data now by wrapping these different operations in these steps from ingest.
[47:43] This allows us again to have all of those advantages of the step where we can retry it.
[47:47] We can wait for a step to finish, and we can see kind of what the application is actually doing at each step. So we have kind of deep observability into our functions.
[47:57] So I'm going to show you how you make a step.
[47:58] But if we go here you can see running retry blocks pausing execution pause for an amount of time or wait for a specified amount of time.
[48:05] There's a crazy amount of stuff that you can do with the steps here, but what we're going to do is have two steps in our function. The first step is going to be for loading the PDF.
[48:14] And then the second step is going to be for embedding it. And kind of chunking it or not chunk it, but adding it to the vector database.
[48:21] So what I'm going to do is going to write two internal functions. The first function is going to be load.
[48:26] And this is going to take in a ingest dot context.
[48:32] And it's going to return a rank chunk and srq results okay. And for now we're just going to go with pass. We're going to have another function.
[48:40] And I'm going to call this Upsert. Now this is going to take in chunks.
[48:46] And what do you call it underscore C this is going to be of type rag chunk and C and it is going to return a rag Upsert results for now.
[48:55] Again we are going to pass. So the idea is I have these two individual steps that I want to run inside of this function. We need to load.
[49:04] And then we need to add to the vector database. And we can make as many steps as we want. In this case it's kind of the logical thing to do. We could even make more steps if we want.
[49:12] And if we did that, then we would have obviously an even more detailed function where we go through everything we can see the timing, all of that kind of stuff.
[49:19] So what I'm going to do down here is I'm going to say chunks and underscore SQ is equal to.
[49:24] And rather than just calling the load function directly, which is what you would do if you're just working kind of standardly in Python, is we're going to wrap this in a step.
[49:33] Now, the way we do that is we say a weight. And then this is going to be CD dot step dot run. And then we put the name of the step.
[49:41] So in this case we can just call this anything human readable that we want. So I'm going to say load and chunk.
[49:45] And then we put the function that we want to call now because we want to call these functions with arguments. What we're going to do is put a lambda and we're going to say lambda.
[49:54] And then this is going to be underscore load. And then we're just going to pass CT, which is this value essentially here right into this load function.
[50:02] Now we don't really need to pass it like this because we could just use this as a global variable inside of the function. But for now that's how I'm going to do it. Now we also have the ability here to specify the output type.
[50:12] So I can say the output type is rag chunk. And I see because like I said this now supports pedantic. All right. Now we're going to do the exact same thing for the next step.
[50:21] So what we're going to do is we're going to say in jest ID is equal to await CT dot step, dot run.
[50:30] This step is going to be called embed and Upsert. And keep in mind like you can name these steps anything that you want.
[50:36] It's more for the logging to see it. We're going to say lambda. And then this is going to be underscore upsert.
[50:45] And then we're going to pass the results from the previous step chunks. And that's our C. And we're going to put the output type equal to the rag.
[50:53] And what is this upsert result okay. So this is how we call the steps. Right. And then what we could do is we could say return ingested dot.
[51:02] And I'm going to go model underscore dump. What this does is it just takes our pedantic model and converts it into Json or a Python object.
[51:10] So kind of Python dictionary sorry.
[51:13] And allows us to return that because these functions need to return something that is what's known as serializable. So we just model dump the what does it pedantic object and we're good to go from there.
[51:23] So that's kind of how we set up the steps right. We're saying, okay, we're going to run this step. We're going to wait for it to finish. Then we're going to run this step. Now, you could run these steps in parallel, right?
[51:32] You could run them at the exact same time. You don't need to wait for one to finish because we're doing these asynchronously. So we could just remove the await. Right.
[51:39] And we could just run them kind of one by one so we could just remove the await. We could run them at the exact same time. We could run it in parallel. Like we can control the flow however we want.
[51:47] But in this case, I do want to wait for that to finish running because they will take a second and I need the result from this one before I can do the result here or before I can execute this.
[51:56] So let's write the context of the functions now. So I'm going to say inside of load what we need to do is get our PDF path.
[52:02] So I'm gonna say CD dot event dot data. And then I'm going to get the PDF path.
[52:09] I'm then going to say the source underscore ID is equal to CD dot event dot data dot get.
[52:19] And I'm going to say source underscore ID. And then I'm going to put PDF path here. Now this is because if I pass a source ID myself then I will use that.
[52:28] If not then we'll just use the PDF path as the source ID we're going to say chunks is equal to load and chunk PDF.
[52:36] We're going to take the PDF path. And what we're going to do is return rag chunk and SC.
[52:43] And we're going to say the chunks is equal to the chunks. And the source ID is equal to the source ID okay.
[52:52] So that is loading. What we're doing right is we're just going to load and chunk the PDF. And we're effectively going to return that result. Now Upskirting.
[52:58] Or we're going to say chunks is equal to chunks and skunks right. The timing is nice here. We know what we're going to be getting from this object.
[53:07] We then are going to say the source ID is equal to chunks and c dot source ID we're going to say the vectors is equal to, and this is going to be the embed text.
[53:20] From the embed text we're going to take in the chunks. And by the way if we wanted to like we could convert this into a step. It's not necessary because it's already kind of a part of this.
[53:28] And this is the long running operation anyways. But we can have, you know, other steps from one of these steps. We can also trigger another function from this ingest function, and we can make it as complex as we want.
[53:39] So I'm going to embed that. I'm going to say IDs because I need to generate a unique ID for all of these vectors. And I'm going to say this is string.
[53:48] And then we're going to say uuid dot Uuid for this is going to create a unique identifier for us.
[53:53] And sorry actually uid five not for we're going to take uid dot namespace and we're going to use namespace URL.
[54:01] Don't worry too much about exactly what this is.
[54:03] Just bear with me because this will identify or make a unique ID we're going to say source underscore ID and this is going to be associated with I.
[54:13] And then we're going to go for I in range Len of yes
[54:22] Len of Vex like that or actually rather than going Vex let's just go Len of chunks although it shouldn't really make a difference.
[54:32] Now that's the IDs. The next thing that we need is the payloads, because we've generated the vector. But I need the ID for every vector. I need the payload for every vector.
[54:39] So I'm going to say payload is equal to. And then this is going to be source. The source is going to be the source ID. So we know where it came from.
[54:47] We're going to say the text is equal to chunk at I. And then sorry this is chunks not chunk. So they had chunks I for I in range.
[54:57] The Len of chunks.
[55:00] So again what we're doing is we're kind of looping through all of the chunks and we're getting what do you call. It's all of the text and the source ID for that. So we can have that as a payload.
[55:08] So we have an ID, we have a payload, we have vectors. Now we're able to actually pass this to the quadrant store so that we can store it there.
[55:15] So we're going to say quadrant storage okay. We're just going to initialize it. We're going to say dot upsert. And then we're gonna pass our IDs our vectors and our payloads.
[55:23] And we're going to return the rank Upsert result. And for this we're going to say ingested is equal to the length of.
[55:31] And then this is going to be what we have here chunks okay. So the number of chunks that we actually ended up ingesting. All right. So that's actually it for this function.
[55:41] You know in theory assuming I didn't make any mistakes which is unlikely, this will run and we will be able to actually see the results running inside of ingest.
[55:49] And we'll be able to upsert this into the quadrant database. So right now let's look at, what we have. We have the ingest server running our is currently running.
[55:58] But we need to stop it and restart it because we made a change here. And it's not in kind of debug mode right now. A reload mode. It's going to take a second to load up here because it's connecting to the database.
[56:07] Okay. We can see that it's all good.
[56:09] What we're going to do now is we're going to go back to our development server and we're going to go apps. We're just going to make sure it's connected. Looks like it is.
[56:17] Let's go to our our functions. Let's view that. And I actually want to test invoking this. So in order to invoke this I'm going to press on invoke.
[56:26] And for my data I'm going to pass my PDF path. And I need to pass a valid PDF path.
[56:34] So what I'm going to do is I'm going to go and get the absolute path to a PDF from my documents, and I'm just going to paste it inside of here. Let me do that now okay. So I just have a path here.
[56:43] I had to escape the slashes because it's not going to allow me to do this in the string due to how like the slashes are, how they escape the string, essentially.
[56:51] Now this is just a link to one of the resources that we actually have for Dev launch, where we have kind of like a DSA roadmap. And anyways, what I'll do is just go and press invoke function.
[57:00] When I do that, we see a new run is triggered. Now it looks like it's just waiting for this to run. So it says running. And then I guess there was an error state finish.
[57:09] Okay, I don't know what that means. File not found error okay. So you can see we had a file not found error. So clearly I kind of made a mistake there.
[57:17] It's going to keep attempting this. A few times based on how the default settings are set up. So what I can do is just cancel that for now. And that's the whole point of having this, right.
[57:25] We could debug this. I'm going to go to functions. Go back here, go to invoke. And I'm now just going to put a new file.
[57:32] And it looks like actually it wasn't two graphs. It was 12 graphs. I'm just looking in my file explorer. So let's try it now we have this new run.
[57:40] We can see a loading chunk look to work pretty fast 48 milliseconds. We get two chunks here because of how much content was in this document.
[57:48] And then we have embed in Upsert. And we can see that we ingested two documents. And that took a little bit longer to go in the vector database.
[57:54] Whereas loading and chunking was very fast right where the embedding, you know, required us to call it open AI. So it takes a second to get the result.
[58:01] And then we have finalization down here. Cool.
[58:05] So that's also just a really nice way to test this right from this UI rather than having to make the front end.
[58:09] So what I'm going to do now is going to move on to the next function, which is going to allow us to actually query our PDFs. Right. So let's make another ingest function.
[58:19] So here we're going to say add ingest.
[58:21] And then this is going to be underscore clients dot creates underscore function for the function. We're going to give this an ID.
[58:30] So we're going to say function underscore id is equal to and this is going to be rag. And then we'll go here query PDF okay.
[58:40] That can be the name. Then we're going to say the trigger is equal to ingest dot trigger event.
[58:47] For the trigger we'll go rag query underscore PDF underscore AI. Because we're using AI to do this. We could do it without AI as well.
[58:55] We're then going to say async define drag underscore query underscore pdf underscore AI.
[59:02] We're going to take in our context which is the ingest dot context like that.
[59:11] And what we're going to do now is start setting up essentially everything that we need to do to query the PDF. Now, the first thing that we're going to do is have a function.
[59:20] Okay, I'm going to call this search. Now for search.
[59:22] We're going to take in a question which is a string.
[59:26] And we're going to take in the top underscore k which by default will be equal to five and which will be an int okay.
[59:35] Now inside of here we're going to say our query vector is equal to embed underscore text.
[59:42] And we're going to pass a list with our question. And then we're going to pull out index zero. The reason for this is that if I want to query my database I need to do it with a vector.
[59:51] So whatever the question is that the user asked I need to embed that. So it's in the same format as everything in the vector database. Because this normally takes in a long list of text.
[1:00:00] We're just going to pass it as a list and then take out the first result. So we'll have this as our query vector. Then what we're going to do is we're going to say our store is equal to quadrant storage.
[1:00:10] And we're going to say found is equal to store dot search. We're going to pass our query vector. And we're going to pass our top k. We don't need to pass it as the keyword parameter.
[1:00:19] Or name parameter, whatever you want to call it. And we're going to say found is equal to store dot search. And we're going to search based on that query vector. We're then going to return our rag.
[1:00:28] And this is going to be search result. And we're going to say contacts is found. And then contacts and sources is found and then sources.
[1:00:37] And we can also just add the return value here which is the rank search result okay. Now if we go down here we've kind of built out the first step.
[1:00:46] But there is more that we need to do. So first thing we're going to get the question from our event data. So we're going to say CT dot event dot data.
[1:00:54] And we're going to pull out what the question is. We're also going to pull at the top K because this is something that will allow the user to pass.
[1:01:01] So we're going to say CT event our data dot get top k and then five. And we're also just going to convert this to an int in case they pass it as a string okay.
[1:01:09] Now we're going to say found is equal to and we're going to await CT dot step dot run.
[1:01:17] We're going to run this step which we're going to call embed and search. And same thing as before. We're going to call this function.
[1:01:23] So we're going to say lambda underscore search. And we're going to pass the question and the top k.
[1:01:30] And we're going to say that the output type. So let's specify that is equal to the rag search result okay.
[1:01:39] Now I don't know why it's giving me that. I didn't want that autocomplete. All right. So we have the output type rag search result. Let's make this left side a little bit smaller.
[1:01:46] And we're running this now as a step. So again it will be retrievable. And we'll have all of those benefits. Now we're just going to copy in the prompt that I'm going to use for the LM.
[1:01:55] Because now once we find the information we need to pass this in a prompt.
[1:02:00] So what I'm going to do is say content block and I'm going to join all of the context.
[1:02:05] So all of the sentences essentially that I found, like this, where I have a dash and then I have the what do you called sentence for C in context is and I'm going to combine them with kind of two new line characters.
[1:02:17] I know this looks a little bit weird, but I'm just taking all of the context in a list and converting it into a string. Then what I'm going to say is the user content.
[1:02:25] So this is essentially what I want to ask.
[1:02:28] Or kind of like the yeah, that the prompt is going to be use the following context to answer the question. Here's the context.
[1:02:34] Then here's the question answer concisely using the context above okay. That's the prompt that I want.
[1:02:39] Now what I'm going to do is I'm going to use an adapter here from what do you call ingest to actually call the AI model.
[1:02:46] So I'm going to say adapter is equal to I dot OpenAI dot adapter. Now for the adapter I need to pass my authorization key.
[1:02:55] This is going to be OS dot get env OpenAI API key. I need to manually pass it here because we're not using the open a client.
[1:03:01] Now we're using the adapter from what do you call it ingest. I'm going to say the model is equal to.
[1:03:10] And then I'm going to pass GPT for zero Dash mini. I'm just going to use a small one because I don't want it to be super expensive.
[1:03:18] And then I'm going to generate a response now by using this AI adapter and generating a response here with the method you're going to see in a second.
[1:03:25] Again, we get the same benefits like we do with the step function, where it will automatically be retried. It will handle the throttling, it will handle the rate limiting.
[1:03:32] As you probably know, when you call these providers, there can be a lot of errors that pop up.
[1:03:38] So we're going to say response or rez is equal to await CD dot step dot I dot infers this is an AI inference.
[1:03:45] It has a special kind of syntax here inside of ingest. We're going to call this the answer. So again it will be observable to us.
[1:03:53] We're going to pass the adapter which is equal to the adapter that we just wrote. We're going to pass the body.
[1:03:59] And for the body this needs to be equal to we're going to pass max tokens equal to 1024.
[1:04:07] We're going to pass the temperature equal to 0.2. This is essentially how random the model is going to be.
[1:04:14] So we want to be pretty low on temperature. Now I'm spelling temperature completely incorrectly. So let's fix that spelling.
[1:04:22] And then we're going to have a message. So we're going to say messages actually is a list. And for the messages the first thing that we're going to do is we're going to say role.
[1:04:31] And this is system. And then the content. Let's fix this. Typing here is going to be equal to kind of a system message.
[1:04:41] And I'm just going to paste in a simple one here. You can make this as detailed as you want.
[1:04:45] And I'm going to say you answer questions using only the provided context to make sure that it really is not going to going crazy, and it's just using what we provide it.
[1:04:53] And then I'm going to say role user and then content. And then I'm going to pass to this again.
[1:05:00] If we fix the typing, the what do we call this up here. The user content okay.
[1:05:08] So that is going to now generate the response for us. Now after the response we need to get the answer. So we're going to say answer is equal.
[1:05:15] To raise this is the default format from OpenAI.
[1:05:18] So we're going to say choices zero message and then content okay.
[1:05:25] Because you can pass multiple things. So this is kind of the way that we need to do it. And then we're going to say dot strip. So we're going to strip off any leading or trailing white spaces.
[1:05:34] Then what we're going to do is we are going to return and we're going to say answer is answer. We're going to say sources.
[1:05:42] And this needs to be as a string.
[1:05:46] So sources is going to be equal to found dot sources like that. And then we're going to say the num underscore context.
[1:05:55] And then what we'll do is we'll just pass the number. So we're going to say Len of found dot contexts okay. So that should pretty much be it in terms of this function.
[1:06:05] Again what we're doing is we have the search step where we're embedding the query. The thing the user asked essentially. And we are then searching for the results in the vector database.
[1:06:13] We are running that as a step. We're creating a simple prompt here to say, okay, here's the information. Here's the question. We're creating an AI adapter.
[1:06:20] We're passing that to the inference step with our messages. And then we're just kind of parsing the response and returning. And it's really not too complex.
[1:06:28] But just because we're doing with ingest I want to explain it a bit more in depth okay.
[1:06:32] Now that we have that we can restart the server again and we should be able to actually run this inference.
[1:06:39] So if we go back we can refresh. Okay. And we now know that we have one document that we added I added about graphs. Right.
[1:06:47] And actually let me open the PDF so you can kind of see what it looks like. Something like this right where we have like some problems, like code problems.
[1:06:53] You know, just like some basic information because we recommend people do and there's a bunch more here. Certain questions on LeetCode during certain days based on our DSA roadmap in development.
[1:07:03] So what I'm going to ask it is something like, you know, what is the importance of graph? I don't know what will come up with something. Right.
[1:07:10] But if I go to functions now, we only have one function. Okay. So let's go back here. My my apologies, guys. Let's shut this down. Okay. Close that. Shut this down.
[1:07:21] And let's add this function to the list. So what do we call this, rag query PDF? I think because we need to serve the function. So we got to add it into that list there.
[1:07:29] Okay.
[1:07:30] Let's rerun the application and apologies. Let's go back. Let's go here refresh.
[1:07:38] And now we see another function is appearing. So let's go to query PDF. Let's go to invoke.
[1:07:44] I think this time we just need to pass top k and questions okay. So we're going to say question.
[1:07:51] And then the question can be like this okay I'm going to ask it something like what is the importance of graph problems.
[1:08:01] Let's see I don't know if that's going to give us an answer, but let's try it okay. So it's running and we could see that it says, you know, embed and search around that step.
[1:08:08] And then I get hit answer and finalization. And then it gave us the answer here.
[1:08:13] So graph problems are important because they help feel comfortable with fundamental concepts such as modeling problems as graphs for my DFS and BFS traversals and managing state and recursion.
[1:08:21] They also enhance blah blah blah.
[1:08:22] This is a direct quote out of that PDF that I showed you, and it says that this is the kind of context that it looked at.
[1:08:29] You can see there's another document that I uploaded kind of as a test, although, you know, it didn't actually use anything from this, it was pulling that context and then it pulled it out of graphs.
[1:08:38] And if we look through the other steps, you know, we can see all of the input output, everything that was going on and kind of the importance of that. Cool. Okay.
[1:08:46] So that worked. We now have the two functions. And to be honest, at this point, like the application is pretty much done. We built a Rag query application.
[1:08:54] But I do want to show you a few other kind of nice features that it just has that we can take advantage of, as well as how we can add a custom front end to this.
[1:09:03] So for the front end, what I'm actually going to do is I'm not going to code it for scratch with you, because it's going to take a little bit of time to do that. I'm going to leave a link in the description to all of the code in this video.
[1:09:12] In that, link, you'll see a Streamlit file. It's going to be called Streamlit app. I'm going to write it in one second for you. You'll see it.
[1:09:20] And you can just copy that and paste it into this project. And it will be a functioning front end for you to use within this application.
[1:09:27] So let me show you what I mean. I'm going to make a new file. I'm going to call it Streamlit underscore app.py.
[1:09:33] Now I'm just going to directly copy this from my other monitor, because I wrote it before the video for the demo. Okay. So I'm just going to paste it directly inside of here.
[1:09:40] And you guys can find it from the link in the description in the GitHub link. Same thing. Literally.
[1:09:44] Just copy it and paste it inside of here, and I'll quickly step through some of the code in terms of calling our function. So you see how that works.
[1:09:52] And then this will just be a functioning front end. I'll show you how to run it so effectively. This extremely application. Really nice UI. You can just build stuff in pure Python.
[1:10:01] You can see that we what do you call it import ingest here as well. We create an ingest client.
[1:10:07] It's really important that we specify the correct app ID and then we don't specify that this is in production because if it's in production
[1:10:14] we need to pass something called an event key, which you can generate on ingest, which is a little bit more complicated if you're going to deploy this for security reasons.
[1:10:22] We have the ability to like save and upload a PDF. So we store it and we can upload it. And then we have things like send the rag ingest event.
[1:10:30] So like I was saying, if you want to actually trigger one of the functions to run on ingest, all you have to do is get the client and then you just send an event.
[1:10:37] So we send the event which is, you know, rag ingest PDF, just like we were kind of doing from the UI, we passed the PDF path and the source ID and that's it.
[1:10:45] And then it just triggers it and it runs it. It ingests it right now. Same thing for running the query event.
[1:10:52] When we run the query event, what's going to happen is it's going to return to us the event ID. Now this is the thing that's a little bit tricky if you want to get the result from an event.
[1:11:01] Because this is not synchronous, you need to send a different request later. So what I mean by that is the result here is not actually going to be the result of the call.
[1:11:10] What it's going to be instead is just kind of like some metadata about this event and how it ran.
[1:11:15] So what I do is I actually just return what's going to end up being here, kind of the event ID and then we have this code
[1:11:22] right here which fetches all of the event runs and then is able to search through this for the most recent event that matches the event ID that we had,
[1:11:31] and then actually get what the result of that is, because, again, an event might take, you know, a day, a minute 10s we don't know how long it's going to take to run.
[1:11:39] So what we do is we kind of run this loop where we're fetching the events, we're looking for this particular event ID, right.
[1:11:45] So we're looking for that event ID and then any of the runs we're getting the most recent run. We're checking its status. If the status is completed succeeded success.
[1:11:54] You know finished one of these things. Then what we're going to do is we are going to return what the output of that is. Otherwise, if it's failed or canceled, we're going to raise an error.
[1:12:02] And if we go past the timeout, then we're going to say that there was a timeout. Then we're going to sleep in between. We're essentially pulling the endpoint to get the result.
[1:12:10] This is all documented extensively in the documentation for ingest. But essentially we just send a request to this endpoint. So we get the API base URL.
[1:12:18] We send a slash events slash event ID slash runs. And then we're good to go. And this is what the, base URL will be right.
[1:12:25] Either in the environment variable or 8288 slash v1 slash. And then this okay.
[1:12:32] Hopefully that makes sense. Again I'm not going to explain the entire front end. But I just want to show you that, you know we wrote it. We can use it. So if we go into another terminal we can type.
[1:12:40] You've run Streamlit run and then the name of this which is Streamlit App.py.
[1:12:47] When we do that, it should open it up for us in the browser. From here, we can just use this UI. Right. So I can ask a question like why?
[1:12:55] Or let's go this, you know, why are graphs. Important we can say okay, we just want to retrieve maybe three chunks.
[1:13:04] We can ask that it's then going to send the event and generate the answer. If we go to ingest, we can see we have a running events right now. Right. Because we sent that from the front end.
[1:13:12] And then it's going to take a second because of the polling, how we have it set up on a little bit of a delay and we should get the results. Okay.
[1:13:19] So you can see we get the answer and it tells us kind of the what do you call it. The sources that it used to get that. Now if we upload a file let me do this okay.
[1:13:27] So I just uploaded a resume here. This actually one of our dev launch students resumes, and, we did that. You could see this triggered ingestion. And if we go back here, this event just ran.
[1:13:36] It's very fast. Ingest PDF and we could go through. We could kind of see what happened here. I don't want to expose this because it has some personal data in it.
[1:13:42] But the point is, you know, you got the idea we embedded, inserted, etc. in this case it was just one chunk. Okay. So that's that.
[1:13:49] That's the front end and that's almost everything.
[1:13:52] The last thing that I will quickly go through is a few things that you can add to the functions for rate limiting and throttling and some more control.
[1:14:00] So you can do a lot with this, right? I, you know, kind of barely scratch the surface of what's possible with this orchestration tool.
[1:14:07] But I want to quickly show you that a nice benefit of this is how easy it is to add like rate limiting.
[1:14:13] So for example, if we go to what is it like overview here you can see that if we want to add throttling we can just go.
[1:14:20] Throttle is ingest throttle. We can say you know count to you know period daytime dot time delta. We can literally just like copy this right.
[1:14:28] Go back to PyCharm. Let's add this in. And now we have throttling automatically applied to this function. Right. Boom. It's there. It's going to work.
[1:14:37] Same thing if I go back here so I can go to flow control here I could implement concurrency right. So you can see we can actually have just concurrency directly inside of here.
[1:14:46] We could add rate limiting. So for example let me just copy one of these okay. So we'll just copy that and paste it inside of here.
[1:14:54] And you can see now that like I've just added rate limiting. And for the rate limiting you're also able to add a key.
[1:14:59] So for something like ingesting the PDF we may want to have a key that's actually relative to the source ID or something. So we can say key source ID.
[1:15:08] So now we're only going to apply that based on this key. And there's just all kinds of other things that you can add here to each of the functions. And we would just shut the application down rerun it.
[1:15:17] And now all of a sudden we have a rate limit. This would mean we can only run this one time every four hours for a given PDF document.
[1:15:24] That's that's kind of how this works to make sure that you're not abusing the functions. There's a lot of other stuff. Again, I'm not going to go through everything.
[1:15:29] We have priority to bouncing, you know, singleton pattern, concurrency, all of that kind of stuff, which is really interesting and makes this a very powerful tool. Okay.
[1:15:38] So with that said, guys, that is going to wrap up this video. I think this is a really cool application. It goes above and beyond the kind of basic, simple rag apps where we just do something locally.
[1:15:49] This is actually something that we now could deploy to production.
[1:15:52] In order to do that, I would suggest following along with the ingest documentation they have some steps on deployment and essentially how you kind of configure security in different applications and how you set up the environments.
[1:16:04] It's not something that I have enough time to cover in this video, but if you guys do want a video on it, then definitely let me know and I can likely team up with interest again to get that done.
[1:16:13] Anyways, that is it. I hope you guys enjoyed the video. If you did make sure leave a like. Subscribe to the channel and I will see you in the next one.
